<script setup lang="ts">
import IndoModal from './IndoModal.vue'
withDefaults(
  defineProps<{
    open: boolean
    title: string
    description?: string
    side?: 'left' | 'right'
    size?: 'md' | 'lg' | 'xl' | 'wide'
    fullscreen?: boolean
    managedFullscreen?: boolean
    businessActions?: boolean
  }>(),
  { businessActions: true },
)
defineEmits<{ 'update:open': [value: boolean]; closeAutoFocus: [event: Event] }>()
</script>
<template>
  <IndoModal
    drawer
    v-bind="$props"
    @close-auto-focus="$emit('closeAutoFocus', $event)"
    @update:open="$emit('update:open', $event)"
  >
    <slot />
    <template v-if="$slots.extra" #extra><slot name="extra" /></template>
    <template v-if="$slots.footer" #footer><slot name="footer" /></template>
  </IndoModal>
</template>
