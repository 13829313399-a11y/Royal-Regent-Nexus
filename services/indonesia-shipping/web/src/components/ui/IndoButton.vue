<script setup lang="ts">
import { LoaderCircle } from '@lucide/vue'
withDefaults(
  defineProps<{
    variant?: 'primary' | 'secondary' | 'outline' | 'soft' | 'ghost' | 'danger'
    size?: 'xs' | 'sm' | 'md'
    loading?: boolean
    disabled?: boolean
    type?: 'button' | 'submit' | 'reset'
  }>(),
  { variant: 'primary', size: 'md', type: 'button' },
)
</script>
<template>
  <button
    class="indo-btn"
    :data-variant="variant"
    :data-size="size"
    :type="type"
    :disabled="disabled || loading"
    :aria-busy="loading || undefined"
  >
    <span class="btn-body" :class="{ 'opacity-0': loading }"><slot /></span>
    <LoaderCircle v-if="loading" aria-hidden="true" class="btn-loader" :size="16" />
  </button>
</template>
