<script setup lang="ts">
withDefaults(defineProps<{ tone?: 'teal' | 'blue' | 'amber' | 'red' | 'emerald' | 'slate'; pulse?: boolean }>(), {
  tone: 'teal',
})
</script>
<template>
  <span class="indo-badge tabular-nums" :data-tone="tone">
    <i v-if="pulse" aria-hidden="true" />
    <slot />
  </span>
</template>
