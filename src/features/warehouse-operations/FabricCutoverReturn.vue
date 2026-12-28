<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ArrowLeft } from '@lucide/vue'
import { WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'

const route = useRoute()
const destination = computed(() => {
  const query = route?.query
  if (typeof query?.cutover_from !== 'string') return
  const fromPreview = query.cutover_from === 'preview'
  return {
    path: WAREHOUSE_HOME + '/fabric-warehouse/inventory',
    query: {
      factory: WAREHOUSE_FACTORY,
      view: 'cutover',
      cutover_batch: fromPreview ? undefined : query.cutover_from,
      cutover_resume: fromPreview ? '1' : undefined,
      cutover_page: query.cutover_page,
      cutover_filter: query.cutover_filter,
    },
  }
})
</script>

<template>
  <RouterLink v-if="destination" :to="destination" class="cutover-return">
    <ArrowLeft :size="16" aria-hidden="true" /> 返回活账切账
  </RouterLink>
</template>

<style scoped>
.cutover-return {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  width: fit-content;
  min-height: 34px;
  color: var(--primary);
  font-size: .875rem;
  font-weight: 620;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.warehouse-page > .cutover-return { margin-inline: 16px; }
</style>
