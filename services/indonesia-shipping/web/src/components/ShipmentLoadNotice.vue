<script setup lang="ts">
import IndoButton from './ui/IndoButton.vue'
import IndoSkeleton from './ui/IndoSkeleton.vue'
defineProps<{ detail?: string; state: 'ready' | 'loading' | 'error' }>()
defineEmits<{ retry: [] }>()
</script>
<template>
  <div v-if="state === 'loading'" role="status"><IndoSkeleton label="正在加载走货明细和物料资料" :rows="5" /></div>
  <div v-else-if="state === 'error'" role="alert" class="notice-error">
    {{ detail || '走货资料加载失败。' }}详情和物料完整载入前不能编辑、保存或导出。
    <IndoButton variant="outline" @click="$emit('retry')">重新加载</IndoButton>
  </div>
</template>
