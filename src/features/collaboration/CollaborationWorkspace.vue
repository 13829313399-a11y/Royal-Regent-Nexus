<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ContactRound, MessagesSquare, Settings2, X } from '@lucide/vue'
import { useMessagingStore } from '@/stores/messaging'
import { useDirectorySummary } from './directorySummary'
import { useDialogFocus } from '@/composables/useDialogFocus'
import { acquireBodyScrollLock, type BodyScrollLockRelease } from '@/lib/bodyScrollLock'
import DirectoryPane from './DirectoryPane.vue'
import ChatPanel from './ChatPanel.vue'
import MessagingPreferencesForm from './MessagingPreferencesForm.vue'

const route = useRoute(),
  router = useRouter(),
  store = useMessagingStore(),
  directory = useDirectorySummary()
const chat = computed(() => route.name === 'messages' && store.ready)
const settings = ref(false),
  dialog = ref<HTMLElement | null>(null)
let release: BodyScrollLockRelease | undefined
useDialogFocus(() => settings.value, dialog, { inertBackground: true, onEscape: () => (settings.value = false) })
watch(settings, (open) => {
  if (open) release ??= acquireBodyScrollLock()
  else {
    release?.()
    release = undefined
  }
})
watch(
  () => store.ready,
  (ready) => {
    if (!ready) settings.value = false
  },
)
watch(
  [() => route.query.conversation, chat],
  ([id, enabled]) => {
    if (enabled && !id) store.selectedId = ''
    if (enabled && typeof id === 'string' && id && id !== store.selectedId) void store.select(id)
  },
  { immediate: true },
)
watch(
  () => route.fullPath,
  () => {
    if (route.name === 'people-directory') directory.lastQuery = { ...route.query }
  },
  { immediate: true },
)
function select(id: string) {
  if (route.query.conversation !== id)
    void router.push({ name: 'messages', query: { ...route.query, conversation: id } })
}
async function message(id: string) {
  const cid = await store.openPeer(id, false)
  if (cid) void router.push({ name: 'messages', query: { conversation: cid } })
}
function back() {
  if (route.query.conversation)
    void router.replace({ name: 'messages', query: { ...route.query, conversation: undefined } })
}
onBeforeUnmount(() => release?.())
</script>
<template>
  <main
    class="rr-connect connect-workspace"
    :data-motion="store.preferences?.motion"
    :data-density="store.preferences?.density"
  >
    <header class="connect-workspace-header">
      <h1 tabindex="-1" data-workspace-focus>{{ store.ready ? '消息与通讯录' : '成员目录' }}</h1>
      <nav class="connect-tabs" aria-label="工作台视图">
        <RouterLink
          v-if="store.ready"
          :to="{ name: 'messages', query: store.selectedId ? { conversation: store.selectedId } : {} }"
          :aria-current="chat ? 'page' : undefined"
        >
          <MessagesSquare :size="16" />
          私信
          <b v-if="store.unread" class="connect-count">{{ store.unread }}</b>
        </RouterLink>
        <RouterLink
          :to="{ name: 'people-directory', query: directory.lastQuery }"
          :aria-current="!chat ? 'page' : undefined"
        >
          <ContactRound :size="16" />
          成员目录
          <small v-if="directory.summary">
            {{ directory.summary.state_counts.online }} / {{ directory.summary.total_members }}
          </small>
        </RouterLink>
      </nav>
      <button v-if="store.ready" class="connect-settings" aria-label="消息设置" @click="settings = true">
        <Settings2 :size="16" />
        <span>设置</span>
      </button>
    </header>
    <ChatPanel v-if="chat" full-page :key="store.identityKey" @select="select" @back="back" />
    <DirectoryPane v-else-if="store.canViewDirectory" @chat="message($event.id)" />
    <p v-if="store.error && !chat" class="connect-error" role="alert">{{ store.error }}</p>
    <Teleport to="body">
      <div v-if="settings" class="rr-connect connect-backdrop" @click.self="settings = false">
        <section
          ref="dialog"
          class="connect-dialog"
          role="dialog"
          aria-modal="true"
          tabindex="-1"
          aria-label="消息设置"
        >
          <header>
            <h2>消息设置</h2>
            <button aria-label="关闭设置" class="connect-icon-button" @click="settings = false">
              <X :size="18" />
            </button>
          </header>
          <MessagingPreferencesForm />
        </section>
      </div>
    </Teleport>
  </main>
</template>
