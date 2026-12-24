<script setup lang="ts">
import { loadingHeaderSections } from './loadingHeaderSections'

defineProps<{ hq: boolean }>()

const hqSlots = [
  'number', 'shipper', 'cutoff', 'contract', 'sailing', 'carrier', 'containerType', 'route',
  'booking', 'container', 'clerk', 'plate', 'seal', 'hqDetails', 'customer', 'hqPo', 'tableName',
] as const
</script>

<template>
  <div v-if="hq" class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
    <slot v-for="name in hqSlots" :key="name" :name="name" />
  </div>
  <div v-else class="space-y-3">
    <section v-for="group in loadingHeaderSections" :key="group.title" :aria-label="group.title">
      <h3 class="mb-1.5 flex items-center gap-2 text-xs font-semibold text-emerald-900">
        {{ group.title }}
        <span aria-hidden="true" class="h-px flex-1 bg-emerald-100" />
      </h3>
      <div class="fields grid min-w-0 items-start gap-x-3 gap-y-2 @min-[332px]:grid-cols-2 @min-[504px]:grid-cols-6 @min-[676px]:grid-cols-4"
        :class="{ '@min-[848px]:grid-cols-5': group.wideColumns === 5 }">
        <slot v-for="name in group.slots" :key="name" :name="name" />
      </div>
    </section>
  </div>
</template>

<style scoped>
/* Keep the full shipper name and its dropdown visible without adding a row. */
@container (332px <= width < 452px) {
  .fields > :deep(.cabinet-shipper) { grid-column: 1 / -1; }
}
@container (width >= 504px) {
  section:first-child > .fields { display: flex; flex-wrap: wrap; }
  section:first-child > .fields > :deep(*) { flex: 1 0 25%; min-width: 0; }
  section:first-child > .fields > :deep(.cabinet-shipper) { min-width: 220px; }
}
@container (width >= 848px) {
  section:first-child > .fields > :deep(*) { flex-basis: 17%; }
}
/* Wrap each five-field row as three plus two, without stranding the last field. */
@container (504px <= width < 676px) {
  .fields > :deep(*) { grid-column: span 2; }
  .fields > :deep(:nth-child(5n+4)), .fields > :deep(:nth-child(5n+5)) { grid-column: span 3; }
}
@container (676px <= width < 848px) {
  .fields > :deep(:nth-child(n+9)) { grid-column: span 2; }
}
</style>
