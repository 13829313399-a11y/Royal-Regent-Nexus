<script setup lang="ts">
defineProps<{ rowNumber?: number; active?: boolean }>()
defineEmits<{ toggle: [] }>()
</script>

<template>
  <button type="button" :aria-label="rowNumber === undefined ? '明细末尾的空白行' : `第 ${rowNumber} 行下方的空白行`" :aria-pressed="!!active"
    class="inline-flex h-7 items-center whitespace-nowrap rounded border border-emerald-200 bg-white px-2 text-[11px] font-medium text-emerald-800 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-600 aria-pressed:bg-emerald-50"
    @click="$emit('toggle')">{{ active ? '移除空行' : '插入空行' }}</button>
</template>
