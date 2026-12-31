<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, RouterLink } from 'vue-router'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import Workspace from '@/features/injection-center/Workspace.vue'
import ReadOnlySchedule from '@/features/injection-center/ReadOnlySchedule.vue'
import { plants } from '@/features/injection-center/model'

const auth = useAuthStore()
const app = useAppStore(),
  route = useRoute()
const factory = computed(() =>
  typeof route.query.factory === 'string' &&
  Object.hasOwn(plants, route.query.factory) &&
  route.query.factory === app.activeFactoryId
    ? route.query.factory
    : '',
)
const readOnly = computed(() => auth.can('injection_center:read', factory.value, 'production')
  && !auth.can('injection_center:manage', factory.value, 'production'))
</script>
<template>
  <template v-if="factory && auth.currentUser?.injection_center_factories?.includes(factory)">
    <ReadOnlySchedule
      v-if="readOnly"
      :key="[factory, auth.currentUser.id, auth.authorizationVersion].join(':')"
      :factory="factory"
      :user-id="auth.currentUser.id"
      :user-name="auth.currentUser.display_name"
    />
    <Workspace v-else :key="factory + '-' + app.authenticatedFactoryContext?.userId" :factory="factory" />
  </template>
  <main v-else class="mx-auto max-w-lg px-6 py-16">
    <h1 class="mb-3 text-xl font-semibold text-slate-900">注塑排产中枢</h1>
    <p v-if="factory" role="status" class="text-slate-600">
      当前账号暂时无法使用本厂排产中枢。请联系管理员核对模块是否开启及本厂生产部的排产权限。
    </p>
    <p v-else role="status" class="text-slate-600">请从华兴、华康 A、华康 B 或华登的生产部进入。</p>
    <RouterLink to="/" class="mt-5 inline-block text-blue-700 underline">返回门户</RouterLink>
  </main>
</template>
