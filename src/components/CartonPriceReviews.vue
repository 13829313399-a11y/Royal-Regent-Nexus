<script setup lang="ts">
import CartonPriceCorrections from './CartonPriceCorrections.vue'
defineProps<{ factoryId: string; supplier?: boolean; viewerKey?: string; embedded?: boolean; expanded?: boolean }>()
const emit = defineEmits<{
  changed: []
  'review-state': [state: { factoryId: string; loading: boolean; readError: string; error: string; pendingCount: number | null; canRead: boolean }]
}>()
</script>

<template>
  <CartonPriceCorrections :visible="!embedded || expanded === true" :factory-id="factoryId" :internal="!supplier" :viewer-key="viewerKey"
    @changed="emit('changed')" @review-state="emit('review-state', $event)" />
</template>
