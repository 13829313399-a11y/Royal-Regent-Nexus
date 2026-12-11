<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowUp, ArrowUpRight } from '@lucide/vue'
import { useMessagingStore } from '@/stores/messaging'
import { useAuthStore } from '@/stores/auth'
import { useWorkCenterStore } from '@/stores/workCenter'
import { directoryApi, type DirectoryMember } from '@/api/directory'
import { useVisibleModules } from '@/composables/useVisibleModules'
import { isModuleDepartmentId, type ModuleDepartmentId } from '@/data/enterpriseMock'
import { getApiErrorMessage } from '@/lib/http'
import MemberDetailPanel from '@/features/collaboration/MemberDetailPanel.vue'
import MessagingPreferencesForm from '@/features/collaboration/MessagingPreferencesForm.vue'

const messaging = useMessagingStore(),
  auth = useAuthStore(),
  center = useWorkCenterStore(),
  route = useRoute(),
  router = useRouter()
const official = ref<DirectoryMember | null>(null),
  error = ref(''),
  status = ref(''),
  saving = ref(false)
const shortcutEdits = ref<string[] | null>(null)
const department = computed<ModuleDepartmentId>(() => {
  const code = auth.currentUser?.profile?.primary_department || ''
  return isModuleDepartmentId(code) ? code : 'engineering'
})
const modules = useVisibleModules(department)
const available = computed(() => modules.value.filter((m) => m.route && m.detailPage !== false))
const selected = computed(() => shortcutEdits.value ?? messaging.preferences?.module_shortcuts ?? [])
const shortcuts = computed(() =>
  (messaging.preferences?.module_shortcuts ?? []).flatMap((id) => available.value.filter((m) => m.id === id)),
)
let request: AbortController | undefined
watch(
  [
    () => messaging.identityKey,
    () => auth.currentUser?.identity?.effective_context_key,
    () => auth.authorizationVersion,
    () => messaging.canViewDirectory,
  ],
  async () => {
    request?.abort()
    official.value = null
    shortcutEdits.value = null
    error.value = ''
    status.value = ''
    saving.value = false
    if (!messaging.canViewDirectory || !auth.currentUser) return
    const req = (request = new AbortController())
    try {
      const result = await directoryApi.getMember(auth.currentUser.id, req.signal)
      if (!req.signal.aborted) official.value = result
    } catch (err) {
      if (!req.signal.aborted) error.value = getApiErrorMessage(err)
    }
  },
  { immediate: true },
)
watch(
  () => route.query.section,
  async (section) => {
    if (section === 'appreciations') {
      await router.replace({ name: 'my-space', query: { ...route.query, section: undefined, item: undefined } })
      await nextTick()
      document.getElementById('my-space')?.scrollIntoView({ block: 'start' })
    } else if (section === 'profile' || section === 'preferences') {
      await nextTick()
      document.getElementById(section)?.scrollIntoView({ block: 'start' })
    }
  },
  { immediate: true },
)
function toggle(id: string) {
  shortcutEdits.value = selected.value.includes(id)
    ? selected.value.filter((v) => v !== id)
    : [...selected.value, id].slice(0, 6)
}
function move(id: string) {
  const ids = [...selected.value],
    index = ids.indexOf(id)
  if (index <= 0) return
  ids.splice(index, 1)
  ids.splice(index - 1, 0, id)
  shortcutEdits.value = ids
}
async function save() {
  if (!messaging.preferences || saving.value) return
  const owner = messaging.identityKey
  saving.value = true
  error.value = ''
  status.value = ''
  try {
    await messaging.savePreferences({ ...messaging.preferences, module_shortcuts: [...selected.value] })
    if (owner === messaging.identityKey) {
      shortcutEdits.value = null
      status.value = '常用入口已保存'
    }
  } catch (err) {
    if (owner !== messaging.identityKey) return
    error.value = getApiErrorMessage(err)
    if ((err as { response?: { status?: number } }).response?.status === 409) {
      try {
        await messaging.refreshPreferences()
      } catch (refreshError) {
        if (owner === messaging.identityKey) error.value = getApiErrorMessage(refreshError)
      }
    }
  } finally {
    if (owner === messaging.identityKey) saving.value = false
  }
}
onBeforeUnmount(() => request?.abort())
</script>
<template>
  <main id="my-space" class="rr-connect connect-space">
    <h1>我的空间</h1>
    <p v-if="error" class="connect-error" role="alert">{{ error }}</p>
    <div class="connect-space-layout">
      <section id="profile" class="connect-space-card">
        <MemberDetailPanel v-if="official" :member="official" />
        <p v-else-if="!error" class="connect-empty">正在读取组织档案…</p>
      </section>
      <div class="connect-space-sections">
        <section v-if="messaging.ready" class="connect-space-card">
          <h2>常用入口</h2>
          <div class="connect-shortcuts">
            <RouterLink v-for="module in shortcuts" :key="module.id" :to="module.route!">
              {{ module.title }}
              <ArrowUpRight :size="15" />
            </RouterLink>
          </div>
          <details>
            <summary>选择并排序入口</summary>
            <label v-for="module in available" :key="module.id" class="connect-check">
              <input
                type="checkbox"
                :checked="selected.includes(module.id)"
                :disabled="saving || (!selected.includes(module.id) && selected.length >= 6)"
                @change="toggle(module.id)"
              />
              {{ module.title }}
              <button
                v-if="selected.includes(module.id)"
                class="connect-icon-button"
                :disabled="saving"
                :aria-label="'上移' + module.title"
                @click.prevent="move(module.id)"
              >
                <ArrowUp :size="14" />
              </button>
            </label>
            <button class="connect-button" :disabled="saving" @click="save">保存入口</button>
          </details>
          <p v-if="status" role="status">{{ status }}</p>
        </section>
        <section class="connect-space-card">
          <h2>我的重点事项</h2>
          <p v-if="center.error || (center.bell && center.bell.health.status !== 'fresh')">部分事项暂不可用</p>
          <RouterLink
            v-for="item in (center.bell?.items ?? []).slice(0, 3)"
            :key="item.id"
            class="connect-work-item"
            :to="{ name: 'notification-center', query: { entry: item.id } }"
          >
            <strong>{{ item.title }}</strong>
            <small>{{ item.reference_label }}</small>
          </RouterLink>
          <RouterLink to="/notifications" class="connect-text-button">
            进入事项工作台
            <ArrowUpRight :size="15" />
          </RouterLink>
        </section>
        <section v-if="messaging.ready" id="preferences" class="connect-space-card">
          <h2>消息偏好</h2>
          <MessagingPreferencesForm />
        </section>
      </div>
    </div>
  </main>
</template>
