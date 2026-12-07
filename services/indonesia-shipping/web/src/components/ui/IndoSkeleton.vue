<script setup lang="ts">
withDefaults(defineProps<{ rows?: number; label?: string }>(), { rows: 3, label: '正在载入工作区' })
</script>
<template>
  <div class="indo-skeleton" role="status">
    <span class="sr-only">{{ label }}</span>
    <span aria-hidden="true" class="skeleton-intro" />
    <span aria-hidden="true" v-for="n in rows" :key="n" class="skeleton-line" />
  </div>
</template>
