<script setup lang="ts">
import { progress } from './pace'

defineProps<{ actual: number; total: number; plan?: number }>()
</script>

<template>
  <span class="ic-progress-track" aria-hidden="true">
    <i :style="{ width: progress(actual, total) + '%' }" />
    <b v-if="plan != null" class="ic-plan-tick" :style="{ left: progress(plan, total) + '%' }" />
  </span>
</template>
