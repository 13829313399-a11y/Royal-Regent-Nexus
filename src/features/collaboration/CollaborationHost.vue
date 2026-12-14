<script setup lang="ts">
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ContactRound, ExternalLink, MessagesSquare, X } from '@lucide/vue'
import { useAuthStore } from '@/stores/auth'
import { useMessagingStore } from '@/stores/messaging'
import { useNotificationSound } from '@/composables/useNotificationSound'
import { useDialogFocus } from '@/composables/useDialogFocus'
import { acquireBodyScrollLock, type BodyScrollLockRelease } from '@/lib/bodyScrollLock'
import { directoryDepartmentLabel } from '@/lib/directoryLabels'
import { setMessageUnread } from '@/lib/documentTitle'
import { registerSurface, preemptSurface, businessPreempted, foregroundSurface } from './panelCoordinator'
import { claimCollaborationNotification } from './notificationClaims'
import { messagingEnabled, resetCapabilityProbe } from './capabilities'
import { useDirectorySummary } from './directorySummary'
import { messagePreview } from './messagePreview'
import ChatPanel from './ChatPanel.vue'
import DirectoryPane from './DirectoryPane.vue'
import MemberIdentity from './MemberIdentity.vue'
import CollaborationEntry from './CollaborationEntry.vue'
import './connect.css'

const messaging = useMessagingStore(),
  auth = useAuthStore(),
  route = useRoute(),
  router = useRouter()
const directory = useDirectorySummary(),
  sound = useNotificationSound()
const root = ref<HTMLElement | null>(null),
  small = ref(innerWidth < 640),
  width = ref(440)
const eligible = computed(() => messaging.canViewDirectory && !auth.currentUser?.force_password_change)
const excludedPages = new Set([
  'login',
  'register',
  'reset-password',
  'change-password',
  'forbidden',
  'material-handover-external',
  'supplier-quality',
])
const privatePage = computed(
  () =>
    route.meta.requiresAuth !== false &&
    !excludedPages.has(String(route.name)) &&
    !String(route.name).startsWith('carton-supplier'),
)
const inWorkspace = computed(() => ['messages', 'people-directory'].includes(String(route.name)))
const sideVisible = computed(() => eligible.value && privatePage.value && messaging.opened && !inWorkspace.value)
const modal = computed(() => sideVisible.value && small.value)
const showingMessages = computed(() => messaging.ready && messaging.panelTab === 'messages')
const notice = ref<{ id: string; cid: string } | null>(null)
const noticeConversation = computed(() => messaging.conversations.find((c) => c.id === notice.value?.cid))
const noticeMessage = computed(
  () => notice.value && messaging.history[notice.value.cid]?.find((m) => m.id === notice.value!.id),
)
let release: BodyScrollLockRelease | undefined,
  observer: MutationObserver | undefined,
  summaryTimer: ReturnType<typeof setInterval> | undefined
let noticeTimer: ReturnType<typeof setTimeout> | undefined,
  opener: HTMLElement | null = null,
  businessFocus: HTMLElement | null = null
let drag: { x: number; width: number; target: HTMLElement; pointer: number } | null = null
const unregister = registerSurface('messages', messaging.closePanel)
function close() {
  messaging.closePanel()
  void nextTick(() => {
    if (!businessPreempted.value && opener?.isConnected) opener.focus({ preventScroll: true })
  })
}
useDialogFocus(() => modal.value, root, {
  inertBackground: true,
  returnFocus: () => opener,
  shouldRestoreFocus: () =>
    !businessPreempted.value && (!foregroundSurface.value || foregroundSurface.value === 'messages'),
  onEscape: close,
})
watch(modal, (value) => {
  if (value) release ??= acquireBodyScrollLock()
  else {
    release?.()
    release = undefined
  }
})
function rememberFocus(event: FocusEvent) {
  if (event.target instanceof HTMLElement && !event.target.closest('.rr-connect, [data-connect-overlay]'))
    businessFocus = event.target
}
watch(sideVisible, async (open) => {
  if (!open) return
  const active = document.activeElement
  opener =
    active instanceof HTMLElement && active !== document.body && !active.closest('.connect-notice')
      ? active
      : businessFocus
  await nextTick()
  if (!modal.value) root.value?.focus({ preventScroll: true })
})
function clearNotice() {
  clearTimeout(noticeTimer)
  notice.value = null
}
watch(
  () => noticeMessage.value?.retracted_at,
  (value) => {
    if (value) clearNotice()
  },
)
watch(
  [() => messaging.identityKey, eligible],
  async ([key, allowed]) => {
    clearNotice()
    directory.clear()
    messaging.closePanel()
    messaging.bind(allowed && messagingEnabled ? key : '')
    if (!allowed) return
    void directory.refresh()
    if (messagingEnabled) {
      await messaging.refreshCapabilities()
      messaging.resume()
    }
  },
  { immediate: true },
)
watch([() => auth.authorizationVersion, () => auth.currentUser?.identity?.effective_context_key], async () => {
  clearNotice()
  if (!eligible.value) return
  if (messagingEnabled) {
    for (const rows of Object.values(messaging.history))
      for (const item of rows)
        if (item.reference) item.reference = { available: false, label: '正在重新核验业务权限' }
    messaging.bind(messaging.identityKey)
    await messaging.refreshCapabilities()
    messaging.resume()
  }
})
watch(() => (messaging.ready ? messaging.unread : 0), setMessageUnread, { immediate: true })
watch(
  () => route.fullPath,
  () => {
    if (!privatePage.value || inWorkspace.value) {
      messaging.closePanel()
      clearNotice()
    }
  },
)
function resume() {
  if (!eligible.value) return
  if (document.hidden || !navigator.onLine) {
    messaging.stopNetwork()
    return
  }
  void directory.refresh()
  if (messagingEnabled && messaging.bound) void messaging.refreshCapabilities().then(messaging.resume)
}
function resize() {
  small.value = innerWidth < 640
}
function setWidth(value: number) {
  width.value = Math.min(560, Math.max(380, value))
}
function dragStart(event: PointerEvent) {
  if (event.button !== 0) return
  const target = event.currentTarget as HTMLElement
  target.setPointerCapture(event.pointerId)
  drag = { x: event.clientX, width: width.value, target, pointer: event.pointerId }
}
function dragMove(event: PointerEvent) {
  if (drag && drag.pointer === event.pointerId) setWidth(drag.width + drag.x - event.clientX)
}
function dragEnd() {
  if (drag?.target.hasPointerCapture(drag.pointer)) drag.target.releasePointerCapture(drag.pointer)
  drag = null
}
async function notification(event: Event) {
  const item = (event as CustomEvent<{ type: string; id: string; conversation_id?: string }>).detail
  if (
    item.type !== 'message.created' ||
    !item.conversation_id ||
    !privatePage.value ||
    !messaging.ready ||
    document.hidden
  )
    return
  const conversation = messaging.conversations.find((c) => c.id === item.conversation_id)
  if (
    !conversation ||
    Date.parse(conversation.mute_until || '') > Date.now() ||
    Date.parse(messaging.preferences?.dnd_until || '') > Date.now()
  )
    return
  if (
    messaging.selectedId === conversation.id &&
    ((sideVisible.value && showingMessages.value) || route.name === 'messages') &&
    document.hasFocus() &&
    document.activeElement?.closest('.connect-chat-main')
  )
    return
  const owner = messaging.identityKey
  if (
    !(await claimCollaborationNotification(owner, item.id)) ||
    owner !== messaging.identityKey ||
    !messaging.ready ||
    document.hidden ||
    !privatePage.value
  )
    return
  if (!messaging.history[conversation.id]?.some((m) => m.id === item.id && !m.retracted_at)) return
  clearNotice()
  notice.value = { id: item.id, cid: conversation.id }
  noticeTimer = setTimeout(clearNotice, 7000)
  if (messaging.preferences?.sound_enabled) {
    sound.soundEnabled.value = true
    void sound.playNotificationSound()
  }
}
async function reply() {
  const cid = notice.value?.cid,
    seq = noticeMessage.value?.message_seq
  if (!cid || businessPreempted.value) return
  clearNotice()
  if (inWorkspace.value) await router.push({ name: 'messages', query: { conversation: cid } })
  else await messaging.openConversationInPanel(cid, seq)
}
function expand() {
  const destination = showingMessages.value
    ? { name: 'messages', query: messaging.selectedId ? { conversation: messaging.selectedId } : {} }
    : { name: 'people-directory' }
  messaging.closePanel()
  void router.push(destination)
}
onMounted(() => {
  document.addEventListener('focusin', rememberFocus)
  document.addEventListener('visibilitychange', resume)
  window.addEventListener('focus', resume)
  window.addEventListener('online', resume)
  window.addEventListener('offline', resume)
  window.addEventListener('resize', resize)
  window.addEventListener('collaboration-notification', notification)
  summaryTimer = setInterval(() => {
    if (eligible.value) void directory.refresh()
  }, 60_000)
  observer = new MutationObserver(() =>
    preemptSurface(
      [...document.querySelectorAll<HTMLElement>('[aria-modal="true"],dialog[open]')].some(
        (el) =>
          !el.closest('.rr-connect,.yl-assistant,.account-menu,.account-menu-overlay') &&
          !!el.getClientRects().length,
      ),
    ),
  )
  observer.observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ['aria-modal', 'open', 'data-state'],
  })
})
onBeforeUnmount(() => {
  unregister()
  observer?.disconnect()
  release?.()
  clearNotice()
  clearInterval(summaryTimer)
  directory.clear()
  messaging.bind('')
  resetCapabilityProbe()
  setMessageUnread(0)
  document.removeEventListener('focusin', rememberFocus)
  document.removeEventListener('visibilitychange', resume)
  window.removeEventListener('focus', resume)
  window.removeEventListener('online', resume)
  window.removeEventListener('offline', resume)
  window.removeEventListener('resize', resize)
  window.removeEventListener('collaboration-notification', notification)
})
</script>
<template>
  <Teleport to="body">
    <CollaborationEntry
      v-if="eligible && route.meta.fullPage && privatePage"
      v-show="!sideVisible && !businessPreempted"
      edge
    />
    <Transition name="connect-slide">
      <aside
        v-if="sideVisible"
        ref="root"
        class="rr-connect connect-chat-side"
        data-connect-overlay
        :data-density="messaging.preferences?.density"
        :data-motion="messaging.preferences?.motion"
        :style="{ '--chat-width': width + 'px' }"
        :role="small ? 'dialog' : 'region'"
        :aria-modal="small || undefined"
        aria-label="消息与通讯录侧栏"
        tabindex="-1"
        @keydown.esc.self="close"
      >
        <div
          v-if="!small"
          role="separator"
          aria-label="调整侧栏宽度"
          aria-orientation="vertical"
          :aria-valuenow="width"
          :aria-valuemin="380"
          :aria-valuemax="560"
          tabindex="0"
          class="connect-resizer"
          @pointerdown="dragStart"
          @pointermove="dragMove"
          @pointerup="dragEnd"
          @pointercancel="dragEnd"
          @lostpointercapture="drag = null"
          @keydown.left.prevent="setWidth(width + 20)"
          @keydown.right.prevent="setWidth(width - 20)"
          @keydown.home.prevent="setWidth(380)"
          @keydown.end.prevent="setWidth(560)"
        />
        <header class="connect-side-header">
          <nav class="connect-tabs" aria-label="侧栏视图">
            <button
              v-if="messaging.ready"
              :aria-pressed="showingMessages"
              @click="messaging.panelTab = 'messages'"
            >
              <MessagesSquare :size="16" />
              消息
            </button>
            <button :aria-pressed="!showingMessages" @click="messaging.panelTab = 'directory'">
              <ContactRound :size="16" />
              找同事
            </button>
          </nav>
          <div>
            <button class="connect-icon-button" aria-label="展开完整工作台" @click="expand">
              <ExternalLink :size="16" />
            </button>
            <button class="connect-icon-button" aria-label="关闭侧栏" @click="close"><X :size="18" /></button>
          </div>
        </header>
        <ChatPanel v-if="showingMessages" :key="messaging.identityKey" @close="close" />
        <DirectoryPane v-else compact :key="messaging.identityKey" @chat="messaging.openPeer($event.id)" />
      </aside>
    </Transition>
    <aside v-if="notice && noticeMessage && noticeConversation" class="rr-connect connect-notice" role="status">
      <button class="connect-notice-main" aria-label="原地回复私信" @pointerdown.prevent @click="reply">
        <MemberIdentity
          :name="noticeConversation.peer.display_name"
          :avatar="noticeConversation.peer.avatar_url"
        />
        <span>
          <strong>{{ noticeConversation.peer.display_name }}</strong>
          <small v-if="noticeConversation.peer.available">
            {{ noticeConversation.peer.org_name }} ·
            {{ directoryDepartmentLabel(noticeConversation.peer.primary_department) }}
          </small>
          <span>{{ messagePreview(noticeMessage) }}</span>
        </span>
      </button>
      <button class="connect-icon-button" aria-label="关闭协作提醒" @click="clearNotice"><X :size="15" /></button>
    </aside>
  </Teleport>
</template>
