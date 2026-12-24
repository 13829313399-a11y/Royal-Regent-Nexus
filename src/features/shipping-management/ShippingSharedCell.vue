<script setup lang="ts">
import { rangeLabel, type CabinetCell } from './cabinetCellMerges'

defineProps<{ index: number; cell: CabinetCell; wholeRemark?: boolean }>()
</script>

<template>
  <td v-if="cell.first === index" :rowspan="cell.span" class="px-2 py-1"
    :class="{ 'bg-emerald-50/60 align-middle ring-1 ring-inset ring-emerald-100': cell.span > 1 }">
    <slot />
    <span v-if="cell.span > 1" class="mt-1 block text-center text-[10px] text-emerald-800">
      {{ wholeRemark ? '整柜共用' : rangeLabel(cell) + '共用' }}
    </span>
  </td>
</template>
