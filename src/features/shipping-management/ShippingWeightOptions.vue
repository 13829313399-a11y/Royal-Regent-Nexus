<script setup lang="ts">
import { computed } from 'vue'
import type { CartonWeights, WeightOption } from './shipmentWeightMappings'

const props = defineProps<{ options: WeightOption[]; weights: CartonWeights; rowNumber: number; unmatched: boolean }>()
const emit = defineEmits<{ choose: [index: number] }>()
const weightsMissing = computed(() => !Number.isFinite(props.weights.grossPerCarton) || !Number.isFinite(props.weights.netPerCarton))
</script>

<template>
  <label v-if="options.length > 1 && weightsMissing" class="mt-1 block max-w-40 text-[11px] text-emerald-900">
    同货号有多组重量
    <select :aria-label="`第${rowNumber}行选择每箱毛重和净重`" class="mt-1 h-7 w-full rounded border border-emerald-200 bg-white" @change="emit('choose', Number(($event.target as HTMLSelectElement).value))">
      <option value="" selected disabled>选择毛重 / 净重（kg）</option>
      <option v-for="(pair, i) in options" :key="i" :value="i">{{ pair.grossPerCarton ?? '—' }} / {{ pair.netPerCarton ?? '—' }} · {{ pair.date }} {{ pair.source }}</option>
    </select>
  </label>
  <span v-else-if="unmatched" class="mt-1 block text-[10px] text-slate-500">无同号重量映射</span>
</template>
