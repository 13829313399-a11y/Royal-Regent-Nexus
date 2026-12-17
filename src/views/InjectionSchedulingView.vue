<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, RouterLink } from 'vue-router'
import { useAppStore } from '@/stores/app'
import Workspace from '@/features/injection-center/Workspace.vue'
import { plants } from '@/features/injection-center/model'

const app = useAppStore(),
  route = useRoute()
const factory = computed(() =>
  typeof route.query.factory === 'string' &&
  Object.hasOwn(plants, route.query.factory) &&
  route.query.factory === app.activeFactoryId
    ? route.query.factory
    : '',
)
</script>
<template>
  <Workspace
    v-if="factory"
    :key="factory + '-' + app.authenticatedFactoryContext?.userId"
    :factory="factory"
  />
  <div v-else class="p-8">
    请从华兴、华康 A、华康 B 或华登的生产部进入。
    <RouterLink to="/" class="text-blue-700">返回门户</RouterLink>
  </div>
</template>
