<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronDown } from '@lucide/vue'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cartonCbmFromSpecification, centimetersFromInches, formatCartonCbm, formatCartonCentimeters, inchesFromCentimeters, mappingDimensionFields, type CartonDimensionField, type CartonDimensions, type CartonSizeOption } from './cartonDimensions'
import { CUBIC_FEET_PER_CBM, shippingNumber } from './shipmentNumbers'

const props = withDefaults(defineProps<{
  modelValue?: number | null
  automatic: number | null
  cartons: number | null
  rowNumber: number
  label?: string
  dimensionsOnly?: boolean
  divisor?: number
  dimensions?: CartonDimensions | null
  options: CartonSizeOption[]
  loadingSizes: boolean
}>(), { divisor: CUBIC_FEET_PER_CBM, label: 'CBM' })
const emit = defineEmits<{
  'update:modelValue': [value: number | null]
  'update:dimensions': [value: CartonDimensions | null]
}>()
const selected = computed(() => props.options.findIndex(option =>
  option.dimensions.cbmPerCarton === props.dimensions?.cbmPerCarton && mappingDimensionFields.every(field =>
    (option.dimensions[field.key] ?? null) === (props.dimensions?.[field.key] ?? null)
    && (option.dimensions[field.rawKey] ?? null) === (props.dimensions?.[field.rawKey] ?? null),
  ),
))
const cartonCbm = computed(() => cartonCbmFromSpecification(props.dimensions))
const totalCbm = computed(() => props.modelValue ?? props.automatic)
const editingCentimeters = ref<CartonDimensionField['key'] | null>(null)

function dimensionValue(field: CartonDimensionField, unit: 'inch' | 'cm') {
  const value = props.dimensions?.[unit === 'inch' ? field.rawKey : field.key]
  if (value == null) return ''
  return unit === 'cm' && editingCentimeters.value !== field.key
    ? formatCartonCentimeters(value)
    : String(Number(value.toPrecision(12)))
}

function selectSize(event: Event) {
  const option = props.options[Number((event.target as HTMLSelectElement).value)]
  if (option) emit('update:dimensions', { ...option.dimensions })
}

function hasSize(dimensions?: CartonDimensions | null) {
  return mappingDimensionFields.some(({ key }) => dimensions?.[key] != null)
}

function sizeLabel(dimensions?: CartonDimensions | null, showNames = false) {
  const empty = !hasSize(dimensions)
  if (empty && !showNames) return '—'
  return mappingDimensionFields.map(({ key, label }) => {
    const value = dimensions?.[key]
    const name = label.charAt(0)
    if (empty) return name
    const number = value == null ? '—' : formatCartonCentimeters(value)
    return showNames ? `${name} ${number}` : number
  }).join(' × ')
}

function optionLabel({ dimensions }: CartonSizeOption) {
  if (dimensions.cbmPerCarton != null) return `${Number(dimensions.cbmPerCarton.toPrecision(6))} CBM/箱`
  return sizeLabel(dimensions) + ' cm'
}

function editDimension(field: CartonDimensionField, unit: 'inch' | 'cm', event: Event) {
  const input = event.target as HTMLInputElement
  const value = shippingNumber(input.value)
  if (input.validity.badInput || (value !== null && value <= 0)) return
  if (unit === 'cm') editingCentimeters.value = field.key
  const inches = unit === 'inch' ? value : inchesFromCentimeters(value, field)
  const centimeters = unit === 'cm' ? value : centimetersFromInches(value, field)
  emit('update:dimensions', { ...props.dimensions, [field.rawKey]: inches, [field.key]: centimeters })
}

function finishDimension(field: CartonDimensionField, unit: 'inch' | 'cm', event: FocusEvent) {
  const input = event.target as HTMLInputElement
  editingCentimeters.value = null
  input.value = dimensionValue(field, unit)
}

function edit(event: Event) {
  const input = event.target as HTMLInputElement
  if (!input.validity.badInput && !input.validity.rangeUnderflow) {
    emit('update:modelValue', shippingNumber(input.value))
  }
}

function finish(event: FocusEvent) {
  const input = event.target as HTMLInputElement
  input.value = String(props.modelValue ?? '')
}
</script>

<template>
  <div class="inline-flex items-center">
    <!-- 自动体积借用占位显示，已有计算结果时与手填值同色。 -->
    <input v-if="!dimensionsOnly" :value="modelValue ?? ''" :placeholder="automatic?.toFixed(2) ?? ''"
      :class="{ 'sheet-value': automatic != null }"
      :aria-label="`第${rowNumber}行${label}`"
      :title="`单位 m³。按外箱尺寸或每箱体积（ft³）÷ ${divisor} 换算。手填总值优先，清空恢复自动计算。`"
      type="number" min="0" step="any" inputmode="decimal"
      class="h-7 w-16 rounded-l border border-emerald-100 bg-white px-1 text-right tabular-nums placeholder:text-emerald-800"
      @input="edit" @blur="finish">
    <Popover>
      <PopoverTrigger as-child>
        <button type="button" :aria-label="dimensionsOnly ? `第${rowNumber}行编辑外箱尺寸` : `第${rowNumber}行外箱尺寸`" title="选择或填写外箱尺寸"
          class="flex h-7 items-center justify-center border border-emerald-100 bg-white text-emerald-800 hover:bg-emerald-50"
          :class="dimensionsOnly ? 'min-w-32 gap-1 rounded px-1' : 'w-6 rounded-r border-l-0'">
          <span v-if="dimensionsOnly" :class="{ 'sheet-value': hasSize(dimensions) }"
            class="flex-1 whitespace-nowrap tabular-nums">{{ sizeLabel(dimensions, true) }}</span>
          <ChevronDown aria-hidden="true" class="size-3.5" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" :aria-label="`第${rowNumber}行外箱尺寸`" class="w-80 space-y-3 border-emerald-200 bg-white p-3 text-xs">
        <label v-if="options.length" class="block space-y-1 text-emerald-900">
          <span>货号映射规格</span>
          <select :value="selected" class="h-8 w-full rounded border border-emerald-200 px-2" @change="selectSize">
            <option :value="-1" disabled>选择尺寸或每箱体积</option>
            <option v-for="(option, index) in options" :key="index" :value="index">
              {{ optionLabel(option) }}
              {{ option.perCarton && option.perCarton !== '默认' ? ` · ${option.perCarton}/箱` : '' }}
              {{ option.customer && option.customer !== '—' ? ` · ${option.customer}` : '' }}
            </option>
          </select>
        </label>
        <p v-else class="text-emerald-800">{{ loadingSizes ? '正在读取货号映射…' : '暂无匹配体积，可填写总 CBM 或外箱尺寸。' }}</p>
        <div class="grid grid-cols-3 gap-2">
          <template v-for="unit in (['inch', 'cm'] as const)" :key="unit">
            <label v-for="field in mappingDimensionFields" :key="field.key" class="min-w-0 text-slate-600">
              {{ unit === 'inch' ? `${field.shortLabel}（inch）` : field.label }}
              <input :value="dimensionValue(field, unit)" type="number"
                min="0" step="any" inputmode="decimal" class="mt-1 h-8 w-full rounded border border-emerald-200 px-1.5"
                @input="editDimension(field, unit, $event)" @blur="finishDimension(field, unit, $event)"
                @keydown.enter.prevent="($event.target as HTMLInputElement).blur()">
            </label>
          </template>
        </div>
        <p class="text-slate-600">L、W 各加 0.25 in，H 加 0.5 in，再乘 2.54 换成厘米。</p>
        <div class="flex items-start justify-between gap-2 text-emerald-900">
          <div class="space-y-1">
            <p>每箱 CBM {{ cartonCbm === null ? '—' : formatCartonCbm(cartonCbm) }}</p>
            <p v-if="cartons !== null && totalCbm !== null">{{ cartons }} 箱 · 本行总 CBM {{ totalCbm.toFixed(2) }}</p>
          </div>
          <button v-if="dimensions" type="button" class="underline" @click="emit('update:dimensions', null)">{{ dimensions.cbmPerCarton == null ? '清空尺寸' : '清空匹配体积' }}</button>
        </div>
      </PopoverContent>
    </Popover>
  </div>
</template>
