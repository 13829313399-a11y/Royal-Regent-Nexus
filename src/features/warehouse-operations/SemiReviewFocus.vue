<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import { Button } from '@/components/ui/button'
const props = defineProps<{ loading: boolean; exists: boolean; matches: boolean; search?: string }>()
const emit = defineEmits<{ all: []; 'clear-search': [] }>()
const route = useRoute()
const router = useRouter()
async function showAll() {
  const query = { ...route.query }
  delete query.review
  delete query.review_status
  emit('all')
  await router.replace({ path: route.path, query })
}
</script>
<template>
  <div class="semi-review-focus">
    <span role="status">
      <template v-if="loading">正在核对申请…</template>
      <template v-else-if="!exists">未找到指定的申请，请核对原单或查看全部审批。</template>
      <template v-else-if="!matches && props.search">当前申请与搜索内容不符。</template>
      <template v-else>仅显示本次申请</template>
    </span>
    <Button v-if="search" variant="ghost" @click="emit('clear-search')">清空搜索</Button>
    <Button variant="outline" @click="showAll">查看全部审批</Button>
  </div>
</template>
<style scoped>
.semi-review-focus {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-block: 12px;
  font-size: 14px;
  color: var(--muted-foreground);
}
</style>
