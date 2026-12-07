<script setup lang="ts">
import { computed } from 'vue'
import { ChevronLeft, ChevronRight } from '@lucide/vue'
import IndoButton from './IndoButton.vue'
const props = withDefaults(defineProps<{ label: string; page?: number; total?: number; pageSize?: number }>(), {
  page: 1,
  pageSize: 25,
})
defineEmits<{ 'update:page': [value: number] }>()
const pages = computed(() => Math.max(1, Math.ceil((props.total ?? 0) / Math.max(props.pageSize, 1))))
</script>
<template>
  <section class="table-shell">
    <header v-if="$slots.toolbar"><slot name="toolbar" /></header>
    <div class="table-scroll" tabindex="0" role="region" :aria-label="label">
      <table>
        <caption class="sr-only">
          {{ label }}
        </caption>
        <thead>
          <slot name="head" />
        </thead>
        <tbody>
          <slot />
        </tbody>
      </table>
    </div>
    <footer v-if="total !== undefined">
      <div class="table-meta">
        <span>共 {{ total }} 条</span>
        <slot name="pagination" />
      </div>
      <div class="pager tabular-nums">
        <IndoButton
          variant="outline"
          size="xs"
          aria-label="上一页"
          :disabled="page <= 1"
          @click="$emit('update:page', page - 1)"
        >
          <ChevronLeft :size="14" />
        </IndoButton>
        {{ page }} / {{ pages }}
        <IndoButton
          variant="outline"
          size="xs"
          aria-label="下一页"
          :disabled="page >= pages"
          @click="$emit('update:page', page + 1)"
        >
          <ChevronRight :size="14" />
        </IndoButton>
      </div>
    </footer>
  </section>
</template>
