<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { ContactRound, MessagesSquare } from '@lucide/vue'
import { useMessagingStore } from '@/stores/messaging'
import { useDirectorySummary } from './directorySummary'

defineProps<{ edge?: boolean }>()
const messaging = useMessagingStore()
const route = useRoute()
const counts = useDirectorySummary()
const label = computed(() => (messaging.ready ? '消息与通讯录' : '成员目录'))
function activate() {
  if (route.name === 'messages' || route.name === 'people-directory') {
    document.querySelector<HTMLElement>('[data-workspace-focus]')?.focus({ preventScroll: true })
    return
  }
  messaging.openPanel()
}
</script>
<template>
  <button
    v-if="messaging.canViewDirectory"
    type="button"
    class="rr-connect connect-entry"
    :class="{ 'connect-entry--edge': edge }"
    :aria-label="label + (messaging.unread && messaging.ready ? '，' + messaging.unread + ' 条未读' : '')"
    :title="label"
    @click="activate"
  >
    <component :is="messaging.ready ? MessagesSquare : ContactRound" :size="17" aria-hidden="true" />
    <span class="connect-entry-label">{{ messaging.ready ? (edge ? '私信' : '私信 / 通讯录') : '成员目录' }}</span>
    <span v-if="!edge && counts.summary" class="connect-online-count">
      <i />
      {{ counts.summary.state_counts.online }} 在线
    </span>
    <b v-if="messaging.ready && messaging.unread" class="connect-count">
      {{ messaging.unread > 99 ? '99+' : messaging.unread }}
    </b>
  </button>
</template>
