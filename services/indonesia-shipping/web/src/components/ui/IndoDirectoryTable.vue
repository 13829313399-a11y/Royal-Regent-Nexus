<script setup lang="ts" generic="T">
import { computed } from 'vue'
import IndoPageSize from './IndoPageSize.vue'
import IndoTableShell from './IndoTableShell.vue'
import IndoSkeleton from './IndoSkeleton.vue'
import IndoEmptyState from './IndoEmptyState.vue'
import IndoButton from './IndoButton.vue'
import { usePageRows } from './usePageRows'
const props = withDefaults(
  defineProps<{
    label: string
    rows: T[]
    loading?: boolean
    error?: string
    empty?: string
    pageSize?: number
    rowKey: (row: T, index: number) => string | number
  }>(),
  { pageSize: 50 },
)
defineEmits<{ retry: [] }>()
const { page, pageSize, visible } = usePageRows(
  computed(() => props.rows),
  props.pageSize,
)
</script>
<template>
  <div v-if="error" class="notice-error" role="alert">
    {{ error }}
    <IndoButton size="xs" variant="outline" @click="$emit('retry')">重新加载</IndoButton>
  </div>
  <IndoSkeleton v-else-if="loading" :label="'正在加载' + label" :rows="5" />
  <IndoEmptyState v-else-if="!rows.length" :title="empty || '暂无匹配资料'" />
  <IndoTableShell v-else v-model:page="page" :label="label" :total="rows.length" :page-size="pageSize">
    <template #head><slot name="head" :visible="visible" /></template>
    <template v-for="(row, i) in visible" :key="rowKey(row, (page - 1) * pageSize + i)">
      <slot :row="row" :index="(page - 1) * pageSize + i" />
    </template>
    <template #pagination>
      <IndoPageSize
        v-model="pageSize"
        :options="[...new Set([10, 25, props.pageSize, 50, 100])].sort((a, b) => a - b)"
      />
    </template>
  </IndoTableShell>
</template>
