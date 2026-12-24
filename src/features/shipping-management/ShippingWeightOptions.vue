<script setup lang="ts">
import { computed } from 'vue'
import { Info } from '@lucide/vue'
import type { CartonWeights, WeightOption } from './shipmentWeightMappings'

const props = defineProps<{ options: WeightOption[]; weights: CartonWeights; rowNumber: number; unmatched: boolean; compact?: boolean }>()
const emit = defineEmits<{ choose: [index: number] }>()
const weightsMissing = computed(() => !Number.isFinite(props.weights.grossPerCarton) || !Number.isFinite(props.weights.netPerCarton))
</script>

<template>
  <label v-if="options.length > 1 && weightsMissing" class="text-[11px] text-emerald-900" :class="compact ? 'flex shrink-0' : 'mt-1 block max-w-40'">
    <span :class="{ 'sr-only': compact }">同货号有多组重量</span>
    <select :aria-label="`第${rowNumber}行选择每箱毛重和净重`" class="h-7 rounded border border-emerald-200 bg-white"
      :class="compact ? 'w-18' : 'mt-1 w-full'" :title="compact ? '同货号有多组重量，请选择每箱毛重和净重（kg）' : undefined"
      @change="emit('choose', Number(($event.target as HTMLSelectElement).value))">
      <option value="" selected disabled>{{ compact ? '选择重量' : '选择毛重 / 净重（kg）' }}</option>
      <option v-for="(pair, i) in options" :key="i" :value="i">{{ pair.grossPerCarton ?? '—' }} / {{ pair.netPerCarton ?? '—' }} · {{ pair.date }} {{ pair.source }}</option>
    </select>
  </label>
  <span v-else-if="unmatched && compact" class="shrink-0 cursor-help text-slate-500" title="无同号重量映射">
    <Info class="size-3.5" aria-hidden="true" />
    <span class="sr-only">无同号重量映射</span>
  </span>
  <span v-else-if="unmatched" class="mt-1 block text-[10px] text-slate-500">无同号重量映射</span>
</template>
